#!/usr/bin/env python3
"""Tests of experiments/final_pass.py (spec 010): the driver that runs every cell of the matrix once. The order, the stop at a failure, the resume and the retry are tested against a fake machine; the
commands the driver asks of the machine and of GitHub are tested with real Git repositories and fake `gh` and `kind`. No cluster, no network, no GitHub.

usage: final_pass_test.py [--self-test]   (--self-test mutates a copy of the driver one way at a time and requires the tests to fail for each)
"""
import contextlib
import csv
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
EXPERIMENTS = os.path.dirname(HERE)
SCRIPT = os.environ.get("FINAL_PASS_SCRIPT", os.path.join(EXPERIMENTS, "final_pass.py"))
sys.path.insert(0, EXPERIMENTS)


def load():
    spec = importlib.util.spec_from_file_location("final_pass_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read(path):
    with open(path) as f:
        return f.read()


class FakeWorld:
    """A machine where everything is as it should be; a test changes what it wants to be wrong."""

    def __init__(self):
        self.commits = {"pull": "a" * 40, "push": "b" * 40}
        self.clean = {"pull": True, "push": True}
        self.trees = {"pull": "tree-pull", "push": "tree-push"}
        self.main = dict(self.trees)
        self.kind = []
        self.runner = True
        self.busy_answers = []  # what the next calls of busy() answer; then []
        self.host_answers = []  # what the next calls of host() answer; then quiet
        self.outcomes = {}  # "scenario/treatment" -> list of (rc, what the run writes), used in turn; then (0, "good")
        self.ran = []
        self.kept = []
        self.finished = []
        self.seconds = 0
        self.after_run = None

    def commit(self, name):
        return self.commits[name]

    def is_clean(self, name):
        return self.clean[name]

    def tree(self, name):
        return self.trees[name]

    def main_tree(self, name):
        return self.main[name]

    def busy(self, name):
        return self.busy_answers.pop(0) if self.busy_answers else []

    def runner_online(self):
        return self.runner

    def clusters(self):
        return self.kind

    def host(self):
        return self.host_answers.pop(0) if self.host_answers else (12000, 0.5)

    def now(self):
        self.seconds += 1
        return f"2026-12-25T{self.seconds // 3600:02d}:{self.seconds // 60 % 60:02d}:{self.seconds % 60:02d}Z"

    def clock(self):
        return self.seconds

    def sleep(self, seconds):
        self.seconds += int(seconds)

    def leaks(self, directory):
        return []

    def finish(self, directory, scenario, treatment):
        self.finished.append(f"{scenario}/{treatment}")
        return ""

    def run_cell(self, scenario, treatment, directory, keep):
        cell = f"{scenario}/{treatment}"
        self.ran.append(cell)
        if keep:
            self.kept.append(cell)
        queue = self.outcomes.get(cell, [])
        rc, what = queue.pop(0) if queue else (0, "good")
        os.makedirs(directory, exist_ok=True)
        with open(os.path.join(directory, "real.log"), "w") as f:
            f.write(f"log of {cell}\n")
        if what != "no-result":
            with open(os.path.join(directory, "result.json"), "w") as f:
                json.dump({"scenario": scenario, "treatment": treatment}, f)
        commits = {"other-code": dict(self.commits, pull="c" * 40), "first-code": {"pull": "a" * 40, "push": "b" * 40}}.get(what, self.commits)
        env = {"git": {"commit": commits["pull"], "tracked_files_modified": what == "modified-tree"}, "git_other_repository": {"commit": commits["push"], "tracked_files_modified": False}}
        with open(os.path.join(directory, "env-manifest.json"), "w") as f:
            json.dump(env, f)
        if self.after_run:
            self.after_run(cell)
        return rc


class Pass(unittest.TestCase):
    def setUp(self):
        self.fp = load()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.real = os.path.join(self.tmp, "evidence", "real")
        self.world = FakeWorld()
        import matrix_tables
        data = matrix_tables.load(os.path.join(EXPERIMENTS, "matrix.json"))
        self.cells = [f"{s}/{t}" for s, t in matrix_tables.cells(data)]

    def call(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = self.fp.main(["--evidence", self.real, *args], world=self.world)
        return rc, out.getvalue()

    def rows(self):
        with open(os.path.join(self.real, "pass.csv"), newline="") as f:
            return list(csv.DictReader(f))

    def directory(self, cell):
        return os.path.join(self.real, *cell.split("/"))

    def failed(self, cell, attempt=1):
        return os.path.join(self.tmp, "evidence", "failed", f"{cell.replace('/', '-')}-{attempt}")

    def test_every_cell_runs_once_in_the_order_of_the_matrix(self):
        rc, out = self.call()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.cells), 35)
        self.assertEqual(self.world.ran, self.cells)
        self.assertEqual([(r["cell"], r["attempt"], r["outcome"], r["exit_code"]) for r in self.rows()], [(c, "1", "done", "0") for c in self.cells])
        for r in self.rows():
            self.assertLess(r["start_utc"], r["end_utc"])
        record = json.loads(read(os.path.join(self.real, "pass.json")))
        self.assertEqual({n: record["repositories"][n]["commit"] for n in ("pull", "push")}, self.world.commits)
        self.assertEqual({n: record["repositories"][n]["tree"] for n in ("pull", "push")}, self.world.trees)

    def test_every_cell_is_a_scenario_that_the_runner_knows(self):
        from xp import scenarios
        for cell in self.cells:
            self.assertIn(cell.split("/")[0], scenarios.SCENARIOS)

    def test_a_completed_pass_runs_nothing_again(self):
        self.call()
        rc, out = self.call()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.world.ran), len(self.cells))

    def test_a_failed_cell_stops_the_pass_and_its_data_leaves_the_results(self):
        third = self.cells[2]
        self.world.outcomes[third] = [(1, "good")]
        rc, out = self.call()
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.world.ran, self.cells[:3])
        self.assertFalse(os.path.exists(self.directory(third)))
        self.assertTrue(os.path.isfile(os.path.join(self.failed(third), "result.json")))
        self.assertEqual(self.rows()[-1]["outcome"], "failed")
        self.assertIn(third, out)

    def test_nothing_runs_until_the_failure_is_answered(self):
        third = self.cells[2]
        self.world.outcomes[third] = [(1, "good")]
        self.call()
        rc, out = self.call()
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.world.ran, self.cells[:3])
        self.assertIn("--retry", out)

    def test_a_retry_needs_one_of_the_four_causes(self):
        third = self.cells[2]
        self.world.outcomes[third] = [(1, "good")]
        self.call()
        for reason in ((), ("--reason", ""), ("--reason", "it was slow"), ("--reason", "result: odd"), ("--reason", "network:")):
            rc, out = self.call("--retry", third, *reason)
            self.assertEqual(rc, 2, (reason, out))
        self.assertEqual(self.world.ran, self.cells[:3])
        rc, out = self.call("--retry", third, "--reason", "network: the tunnel name never resolved")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.ran, self.cells[:3] + self.cells[2:])
        rows = [r for r in self.rows() if r["cell"] == third]
        self.assertEqual([(r["attempt"], r["outcome"]) for r in rows], [("1", "failed"), ("2", "done")])
        self.assertEqual(rows[1]["reason"], "network: the tunnel name never resolved")

    def test_only_the_cell_that_failed_can_be_retried(self):
        self.world.outcomes[self.cells[2]] = [(1, "good")]
        self.call()
        for cell in (self.cells[0], self.cells[3], "no-such/push"):
            rc, out = self.call("--retry", cell, "--reason", "host: reboot")
            self.assertEqual(rc, 2, (cell, out))
        self.assertEqual(self.world.ran, self.cells[:3])

    def test_an_attempt_that_never_ended_counts_as_failed(self):
        self.call()
        rows = self.rows()[:2]
        rows.append(dict(rows[0], cell=self.cells[2], end_utc="", exit_code="", outcome="running"))
        with open(os.path.join(self.real, "pass.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        self.world.ran = []
        rc, out = self.call()
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.world.ran, [])
        rc, out = self.call("--retry", self.cells[2], "--reason", "host: the machine restarted")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.ran, self.cells[2:])
        self.assertEqual([(r["attempt"], r["outcome"]) for r in self.rows() if r["cell"] == self.cells[2]], [("1", "interrupted"), ("2", "done")])
        self.assertTrue(os.path.isdir(self.failed(self.cells[2])))

    def test_a_failed_check_that_is_the_behaviour_of_the_treatment_is_kept_as_the_result(self):
        third = self.cells[2]
        self.world.outcomes[third] = [(1, "good")]
        self.call()
        for reason in ("network: no", "because", "result:"):
            rc, out = self.call("--accept", third, "--reason", reason)
            self.assertEqual(rc, 2, (reason, out))
        rc, out = self.call("--accept", third, "--reason", "result: the drift was not corrected")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.finished, [third])
        self.assertTrue(os.path.isfile(os.path.join(self.directory(third), "result.json")))
        self.assertFalse(os.path.exists(self.failed(third)))
        self.assertEqual((self.rows()[-1]["outcome"], self.rows()[-1]["reason"]), ("accepted", "result: the drift was not corrected"))
        rc, out = self.call()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.ran, self.cells)

    def test_an_attempt_without_a_result_cannot_be_kept(self):
        third = self.cells[2]
        self.world.outcomes[third] = [(1, "no-result")]
        self.call()
        rc, out = self.call("--accept", third, "--reason", "result: odd")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.rows()[-1]["outcome"], "failed")

    def test_a_run_without_result_or_from_other_code_is_not_done(self):
        for n, what in enumerate(("no-result", "other-code", "modified-tree")):
            self.real = os.path.join(self.tmp, str(n), "evidence", "real")
            self.world = FakeWorld()
            self.world.outcomes[self.cells[0]] = [(0, what)]
            rc, out = self.call()
            self.assertEqual(rc, 1, (what, out))
            self.assertEqual(self.rows()[-1]["outcome"], "failed", what)

    def test_a_refusal_of_the_runner_is_not_an_attempt(self):
        self.world.outcomes[self.cells[0]] = [(2, "no-result")]
        rc, out = self.call()
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.rows(), [])
        self.assertFalse(os.path.exists(self.directory(self.cells[0])))

    def test_the_pass_does_not_begin_on_a_modified_checkout_or_another_main(self):
        for change in ({"clean": {"pull": False, "push": True}}, {"clean": {"pull": True, "push": False}}, {"main": {"pull": "tree-pull", "push": "other"}}, {"main": {"pull": "other", "push": "tree-push"}}):
            self.world = FakeWorld()
            for key, value in change.items():
                setattr(self.world, key, value)
            rc, out = self.call()
            self.assertEqual(rc, 2, (change, out))
            self.assertEqual(self.world.ran, [])
            self.assertFalse(os.path.exists(os.path.join(self.real, "pass.json")))

    def test_a_cell_does_not_start_when_the_code_or_main_changed_or_a_cluster_is_left(self):
        def move_commit(w):
            w.commits["pull"] = "d" * 40

        def move_main(w):
            w.main["push"] = "other"

        def dirty(w):
            w.clean["pull"] = False

        def leave_cluster(w):
            w.kind = ["dev-cluster"]

        for n, change in enumerate((move_commit, move_main, dirty, leave_cluster)):
            self.real = os.path.join(self.tmp, str(n), "evidence", "real")
            self.world = FakeWorld()
            self.world.after_run = lambda cell, change=change: change(self.world) if cell == self.cells[0] else None
            rc, out = self.call()
            self.assertEqual(rc, 2, (change.__name__, out))
            self.assertEqual(self.world.ran, self.cells[:1], change.__name__)
            self.assertEqual([r["cell"] for r in self.rows()], self.cells[:1], change.__name__)

    def test_the_pass_waits_for_idle_workflows_and_a_quiet_host(self):
        self.world.busy_answers = [["cd-checks"], ["cd-checks"]]
        self.world.host_answers = [(3000, 0.5), (12000, 5.2)]
        rc, out = self.call()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.ran, self.cells)
        self.assertGreaterEqual(self.world.seconds, 4 * self.fp.POLL_S)

    def test_the_pass_gives_up_when_the_workflows_or_the_host_stay_busy(self):
        for n, wrong in enumerate(("busy_answers", "host_answers")):
            self.real = os.path.join(self.tmp, str(n), "evidence", "real")
            self.world = FakeWorld()
            setattr(self.world, wrong, [["ci-pipeline"] if wrong == "busy_answers" else (3000, 0.5)] * 1000)
            rc, out = self.call()
            self.assertEqual(rc, 2, (wrong, out))
            self.assertEqual(self.world.ran, [])

    def test_a_workflow_that_takes_longer_than_half_an_hour_is_waited_for(self):
        """The CD checks of the push repository take about 30 minutes on a commit of a run (the final pass stopped once on this)."""
        self.world.busy_answers = [["CD checks"]] * 70
        rc, out = self.call()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.ran, self.cells)

    def change_code(self, pull="d" * 40, push="e" * 40):
        self.world.commits = {"pull": pull, "push": push}
        self.world.trees = {"pull": "tree-" + pull, "push": "tree-" + push}
        self.world.main = dict(self.world.trees)

    def record(self):
        return json.loads(read(os.path.join(self.real, "pass.json")))

    def stop_at_the_third_cell(self):
        self.world.outcomes[self.cells[2]] = [(1, "good")]
        self.call()

    def test_a_change_of_code_is_recorded_with_its_cause_and_the_pass_goes_on_from_it(self):
        self.stop_at_the_third_cell()
        first = self.record()["repositories"]
        self.change_code()
        rc, out = self.call("--retry", self.cells[2], "--reason", "instrument: the validator")
        self.assertEqual(rc, 2, out)  # not before the change is recorded
        rc, out = self.call("--new-code", "--reason", "instrument: the validator was wrong")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.ran, self.cells[:3])  # it records, it runs nothing
        rc, out = self.call("--retry", self.cells[2], "--reason", "instrument: the validator")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.world.ran, self.cells[:3] + self.cells[2:])
        self.assertEqual(self.record()["repositories"], first)  # what the pass began with stays
        (change,) = self.record()["changes"]
        self.assertEqual(change["reason"], "instrument: the validator was wrong")
        self.assertRegex(change["utc"], r"^2026-12-25T")
        self.assertEqual({n: change["repositories"][n]["commit"] for n in ("pull", "push")}, self.world.commits)
        self.assertEqual({n: change["repositories"][n]["tree"] for n in ("pull", "push")}, self.world.trees)

    def test_a_second_change_of_code_is_added_to_the_first(self):
        self.stop_at_the_third_cell()
        self.change_code()
        self.call("--new-code", "--reason", "instrument: one")
        self.change_code("f" * 40, "0" * 40)
        rc, out = self.call("--new-code", "--reason", "instrument: two")
        self.assertEqual(rc, 0, out)
        self.assertEqual([c["reason"] for c in self.record()["changes"]], ["instrument: one", "instrument: two"])
        rc, out = self.call("--retry", self.cells[2], "--reason", "instrument: two")
        self.assertEqual(rc, 0, out)

    def test_a_run_of_the_code_before_the_change_is_not_done_after_it(self):
        self.stop_at_the_third_cell()
        self.change_code()
        self.call("--new-code", "--reason", "instrument: one")
        self.world.outcomes[self.cells[2]] = [(0, "first-code")]
        rc, out = self.call("--retry", self.cells[2], "--reason", "instrument: one")
        self.assertEqual(rc, 1, out)

    def test_only_a_fault_of_the_instrument_is_a_cause_to_change_the_code(self):
        self.stop_at_the_third_cell()
        self.change_code()
        for reason in ((), ("--reason", "network: x"), ("--reason", "result: x"), ("--reason", "instrument:")):
            rc, out = self.call("--new-code", *reason)
            self.assertEqual(rc, 2, (reason, out))
        self.assertNotIn("changes", self.record())

    def test_a_change_of_code_is_recorded_only_when_there_is_one_and_both_main_hold_it(self):
        self.stop_at_the_third_cell()
        rc, out = self.call("--new-code", "--reason", "instrument: x")
        self.assertEqual(rc, 2, out)  # nothing changed
        self.change_code()
        self.world.main["push"] = "other"
        rc, out = self.call("--new-code", "--reason", "instrument: x")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("changes", self.record())

    def test_a_change_of_code_needs_a_pass_that_has_begun(self):
        rc, out = self.call("--new-code", "--reason", "instrument: x")
        self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(os.path.join(self.real, "pass.json")))

    def test_push_needs_its_runner_and_pull_does_not(self):
        self.world.runner = False
        rc, out = self.call()
        first_push = next(i for i, c in enumerate(self.cells) if c.endswith("/push"))
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.world.ran, self.cells[:first_push])

    def test_only_the_cluster_of_the_last_cell_is_kept_and_only_when_asked(self):
        self.call()
        self.assertEqual(self.world.kept, [])
        self.real = os.path.join(self.tmp, "kept", "evidence", "real")
        self.world = FakeWorld()
        self.call("--keep-last")
        self.assertEqual(self.world.kept, self.cells[-1:])

    def test_the_list_says_where_each_cell_stands_and_runs_nothing(self):
        self.world.outcomes[self.cells[1]] = [(1, "good")]
        self.call()
        self.world.ran = []
        rc, out = self.call("--list")
        self.assertEqual(rc, 0, out)
        lines = dict(l.split()[:2] for l in out.splitlines() if "/" in l.split()[0])
        self.assertEqual([lines[c] for c in self.cells[:3]], ["done", "failed", "-"])
        self.assertEqual(len(lines), len(self.cells))
        self.assertEqual(self.world.ran, [])


FAKE_GH = r'''#!/usr/bin/env bash
echo "$*" >>"${FAKE_LOG}"
case "$*" in
  "api repos/o/pull/git/ref/heads/main --jq .object.sha") echo headsha ;;
  "api repos/o/pull/git/commits/headsha --jq .tree.sha") echo maintree ;;
  "api repos/o/pull/actions/runs?per_page=50 "*) printf '%s' "${FAKE_RUNS:-}" ;;
  "api repos/o/push/actions/runners "*) printf '%s\n' "${FAKE_ONLINE:-0}" ;;
  *) echo "unexpected gh call: $*" >&2; exit 99 ;;
esac
'''


class Commands(unittest.TestCase):
    """The commands behind the fake world."""

    def setUp(self):
        self.fp = load()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        bin_ = os.path.join(self.tmp, "bin")
        os.makedirs(bin_)
        for name, text in (("gh", FAKE_GH), ("kind", "#!/usr/bin/env bash\nprintf '%s\\n' ${FAKE_CLUSTERS:-}\n")):
            path = os.path.join(bin_, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
        self.repos = {}
        for name in ("pull", "push"):
            repo = os.path.join(self.tmp, name)
            os.makedirs(repo)
            with open(os.path.join(repo, "file"), "w") as f:
                f.write(name)
            for args in (("init", "-q"), ("add", "file"), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c")):
                subprocess.run(["git", "-C", repo, *args], check=True)
            self.repos[name] = repo
        self.log = os.path.join(self.tmp, "gh.log")
        open(self.log, "w").close()
        self.old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.old)))
        os.environ.update(PATH=bin_ + os.pathsep + os.environ["PATH"], FAKE_LOG=self.log)
        self.world = self.fp.World(self.repos, slugs={"pull": "o/pull", "push": "o/push"})

    def git(self, name, *args):
        return subprocess.run(["git", "-C", self.repos[name], *args], check=True, capture_output=True, text=True).stdout.strip()

    def test_commit_tree_and_modified_checkout_are_read_from_git(self):
        self.assertEqual(self.world.commit("pull"), self.git("pull", "rev-parse", "HEAD"))
        self.assertEqual(self.world.tree("push"), self.git("push", "rev-parse", "HEAD^{tree}"))
        with open(os.path.join(self.repos["pull"], "untracked"), "w") as f:
            f.write("x")
        self.assertTrue(self.world.is_clean("pull"))
        with open(os.path.join(self.repos["pull"], "file"), "w") as f:
            f.write("changed")
        self.assertFalse(self.world.is_clean("pull"))

    def test_the_tree_of_main_is_read_from_github(self):
        self.assertEqual(self.world.main_tree("pull"), "maintree")

    def test_a_run_that_is_queued_or_in_progress_is_busy_and_a_completed_one_is_not(self):
        os.environ["FAKE_RUNS"] = "completed\tdone-one\nqueued\tcd-checks\nin_progress\tci-pipeline\nwaiting\tpromote\n"
        self.assertEqual(self.world.busy("pull"), ["cd-checks", "ci-pipeline", "promote"])
        os.environ["FAKE_RUNS"] = "completed\tdone-one\n"
        self.assertEqual(self.world.busy("pull"), [])

    def test_the_runner_is_online_only_when_github_counts_one(self):
        self.assertFalse(self.world.runner_online())
        os.environ["FAKE_ONLINE"] = "1"
        self.assertTrue(self.world.runner_online())

    def test_only_the_clusters_of_the_experiment_count(self):
        os.environ["FAKE_CLUSTERS"] = "girus qa-cluster other"
        self.assertEqual(self.world.clusters(), ["qa-cluster"])

    def test_a_question_that_github_does_not_answer_is_an_error(self):
        self.world.slugs["pull"] = "o/unknown"
        with self.assertRaises(self.fp.Stop):
            self.world.main_tree("pull")

    def test_the_runner_of_a_cell_is_called_with_the_push_checkout_and_keep_only_when_asked(self):
        record = os.path.join(self.tmp, "argv")
        fake = os.path.join(self.tmp, "run.py")
        with open(fake, "w") as f:
            f.write(f"import sys\nopen({record!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\nsys.exit(1)\n")
        self.world.runner_script = fake
        self.assertEqual(self.world.run_cell("rollback", "push", "/e", False), 1)
        self.world.run_cell("rollback", "pull-polling", "/e", True)
        first, second = read(record).splitlines()
        self.assertEqual(first, f"--treatment push --scenario rollback --github --evidence /e --push-repo {self.repos['push']}")
        self.assertEqual(second, f"--treatment pull-polling --scenario rollback --github --evidence /e --push-repo {self.repos['push']} --keep")


def mutations():
    """One defect at a time in a copy of the driver: (name, old, new). The self-test requires the tests to fail for each."""
    return [
        ("the cells are not run in the order of the matrix", "return [f\"{s}/{t}\" for s, t in matrix_tables.cells(data)]", "return sorted(f\"{s}/{t}\" for s, t in matrix_tables.cells(data))"),
        ("a completed cell is run again", 'if state in ("done", "accepted"):', 'if state == "nothing":'),
        ("a failed cell is run again without being asked", 'if state in ("failed", "running") and cell != args.retry:', 'if state == "running" and cell != args.retry:'),
        ("an attempt that never ended is run again without being asked", 'if state in ("failed", "running") and cell != args.retry:', 'if state == "failed" and cell != args.retry:'),
        ("a failure does not stop the pass", "return 1  # a failed cell stops the pass", "continue"),
        ("the data of a failed cell stays among the results", "set_aside(evidence, cell, attempt)  # out of the results", "pass"),
        ("any reason is a cause", 'return cause.strip() in causes and text.strip() != ""', "return True"),
        ("a reason without text is a cause", 'and text.strip() != ""', ""),
        ("a run without result is done", 'os.path.isfile(os.path.join(directory, "result.json"))', "True"),
        ("a run of other code is done", 'tree["commit"] == repositories[name]["commit"]', "True"),
        ("a run of a modified tree is done", 'tree["tracked_files_modified"] is False', "True"),
        ("a refusal counts as an attempt", "if rc == 2:", "if rc == -1:"),
        ("the pass begins on another main", 'if world.main_tree(name) != repo["tree"]:', "if False:"),
        ("the pass goes on after the code moved", 'if world.commit(name) != repo["commit"]:', "if False:"),
        ("a modified checkout is not seen", "if not world.is_clean(name):", "if False:"),
        ("a cluster left behind is not seen", "if world.clusters():", "if False:"),
        ("push starts without its runner", 'if treatment == "push" and not world.runner_online():', "if False:"),
        ("running workflows are not waited for", "lambda: not any(world.busy(name) for name in SLUGS)", "lambda: True"),
        ("a busy host is not waited for", "lambda: quiet(world.host())", "lambda: True"),
        ("every cluster is kept", "keep = args.keep_last and cell == order[-1]", "keep = True"),
        ("an attempt without result is accepted", "if not complete(source, current(record)):", "if False:"),
        ("queued runs are not busy", 'if status != "completed":', 'if status == "in_progress":'),
        ("an offline runner counts", 'int(count) >= 1', "True"),
        ("every cluster of the host counts", "if c in CLUSTERS", "if c"),
        ("a command that fails is taken for an empty answer", "if r.returncode != 0:", "if False:"),
        ("a change of code needs no cause", 'not reason_is(args.reason, ("instrument",))', "False"),
        ("a change of code is recorded when nothing changed", 'if all(repositories[name]["commit"] == current(record)[name]["commit"] for name in repositories):', "if False:"),
        ("a change of code is recorded from what main does not hold", "check_code(world, repositories)  # the new code is what both main hold", "pass"),
        ("the pass goes on with the code it began with", 'return record["changes"][-1]["repositories"] if record.get("changes") else record["repositories"]', 'return record["repositories"]'),
        ("a later change of code replaces the earlier in the record", 'record.setdefault("changes", []).append(', 'record.update(changes=[]) or record["changes"].append('),
        ("a workflow of half an hour stops the pass", "IDLE_WAIT_S, QUIET_WAIT_S, POLL_S = 3600, 1200, 30", "IDLE_WAIT_S, QUIET_WAIT_S, POLL_S = 1800, 1200, 30"),
        ("the runner is called without the push checkout", '"--push-repo", self.repos["push"]', '"--push-repo", ""'),
    ]


def run_tests(script):
    return subprocess.run([sys.executable, os.path.abspath(__file__)], capture_output=True, text=True, env=dict(os.environ, FINAL_PASS_SCRIPT=script), timeout=600)


def self_test():
    if run_tests(SCRIPT).returncode != 0:
        print("FAIL self-test: the tests must pass on the unmodified driver")
        return 1
    print("ok   self-test: the unmodified driver passes")
    failures = 0
    for name, old, new in mutations():
        d = tempfile.mkdtemp()
        try:
            text = read(SCRIPT)
            if text.count(old) != 1:
                print(f"FAIL self-test: cannot apply the defect '{name}' (pattern found {text.count(old)} times)")
                failures += 1
                continue
            copy = os.path.join(d, "final_pass.py")
            with open(copy, "w") as f:
                f.write(text.replace(old, new))
            try:
                compile(text.replace(old, new), copy, "exec")
            except SyntaxError:
                print(f"FAIL self-test: the defect '{name}' does not leave a program")
                failures += 1
                continue
            if run_tests(copy).returncode == 0:
                print(f"FAIL self-test: the tests did not catch '{name}'")
                failures += 1
            else:
                print(f"ok   self-test: '{name}' is caught")
        finally:
            shutil.rmtree(d)
    print(f"final-pass self-test: {'all defects caught' if not failures else str(failures) + ' not caught'}")
    return 1 if failures else 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    unittest.main()
